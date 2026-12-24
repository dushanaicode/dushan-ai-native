# 第三方依赖声明

本文件说明 `dushan-deskbase` 的依赖许可政策、已登记例外、随仓组件与缺许可正文依赖补充，供使用者、维护者和二进制分发者查阅，并与仓库根目录的 [LICENSE](../LICENSE)（MIT 许可证）及全仓汇总声明 [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES) 索引保持一致。本文件不替代依赖包自己的版权、许可正文与 NOTICE 声明；发行清单由锁定依赖和本地安装的包生成，Windows 安装包会同时随附 `LICENSE`、`THIRD-PARTY-NOTICES`、`THIRD_PARTY_NOTICES.md` 与生成的 `THIRD_PARTY_LICENSES.md`。

## 依赖许可政策

许可检查覆盖 Windows 的 Rust 运行时、构建期依赖，以及 pnpm 生产依赖。Rust 来源限于 crates.io 和本仓库许可检查认可的本地依赖。

宽松许可白名单为：MIT、MIT-0、Apache-2.0、Apache-2.0 WITH LLVM-exception、BSD-2-Clause、BSD-3-Clause、ISC、Zlib、Unicode-3.0、Unicode-DFS-2016、CC0-1.0、0BSD、BSL-1.0、Unlicense、CDLA-Permissive-2.0。

`OR` 表达式至少一个分支须获准，`AND` 表达式所有分支都须获准；`WITH` 只批准白名单中的完整组合。白名单外的许可须由维护者登记包名、原始许可表达式、理由和适用范围。例外不自动扩展到其他包或其他许可表达式，退出依赖图的例外必须移除。

## 会员客服实时连接

Windows 发行清单按包内正文收录 `tokio-tungstenite 0.30.0`（MIT）、`tungstenite 0.30.0`（MIT OR Apache-2.0）、`data-encoding 2.11.1`（MIT）和 `futures-util 0.3.34`（MIT OR Apache-2.0）。TLS 沿用 rustls 和系统信任根。

## 当前例外

以下条目与 `scripts/check-licenses.mjs` 的 `LICENSE_EXCEPTIONS` 一一对应，均为 Rust 依赖。

| 包名 | 许可 | 范围 | 理由 |
| --- | --- | --- | --- |
| option-ext | MPL-2.0 | Windows 运行时依赖 | tauri → dirs → dirs-sys → option-ext，用于运行时定位系统目录；发行时保留许可并提供同版本源码链接 |
| cssparser | MPL-2.0 | 构建期 HTML/CSS 处理 | tauri-build → tauri-utils → dom_query → cssparser，用于构建时解析 CSS |
| cssparser-macros | MPL-2.0 | 构建期过程宏 | tauri-build → tauri-utils → dom_query → cssparser → cssparser-macros，用于生成 CSS 解析代码 |
| dtoa-short | MPL-2.0 | 构建期数字格式化 | tauri-build → tauri-utils → dom_query → cssparser → dtoa-short，用于构建时输出 CSS 数值 |
| selectors | MPL-2.0 | 构建期 HTML/CSS 处理 | tauri-build → tauri-utils → dom_query → selectors，用于构建时匹配 CSS 选择器 |

## 分发二进制时生成完整清单

在仓库根目录加载隔离环境，使用与安装依赖时相同的 pnpm 存储。依赖已在本地缓存时，可保持 Cargo 离线：

```powershell
$isolated = node scripts/environment.mjs | ConvertFrom-Json
foreach ($item in $isolated.PSObject.Properties) { Set-Item -Path "env:$($item.Name)" -Value $item.Value }
$env:CARGO_NET_OFFLINE = "true"
node scripts/check-licenses.mjs --notices Temp/check/THIRD_PARTY_LICENSES.md
```

清单包含 Windows x86_64-pc-windows-msvc 的 Rust 运行时依赖和 pnpm 生产依赖，排除构建、开发和过程宏依赖。生成器保留包内许可正文、合并相同正文，并列出 MPL-2.0 包的同版本源码链接。

脚本按包名、版本和许可表达式核对 [已核准的正文摘要](scripts/approved-licenses.json)。摘要使用 UTF-8 文本，将换行统一为 LF 并去掉首尾空白后计算 SHA-256。包根许可文件及根目录下与声明匹配的 REUSE 文本按整组核对，附带组件另按相对路径核对。更新依赖时，先对照锁文件、上游发布包和完整许可条款核实归属，再更新摘要。仅含路径或授权通知的包还须核对本文件的补录小节。

分发前检查清单中的“缺许可正文”表并补齐所列内容，将清单、本文件以及仓库根目录的 `LICENSE` 与 `THIRD-PARTY-NOTICES` 随二进制一同提供，保留适用的版权与 NOTICE 声明。若修改 MPL-2.0 文件，还须提供对应的修改源码及获取方式。

## 界面组件库改编源码（src/kit）

- **shadcn/ui**（`src/kit/ui/`）：改编自 [shadcn-ui/ui](https://github.com/shadcn-ui/ui)（commit `d2fba50`，new-york-v4），采用 **MIT** 许可，`Copyright (c) 2023 shadcn`，原件见 [src/kit/ui/LICENSE](src/kit/ui/LICENSE)（并收录于仓库根 `THIRD-PARTY-NOTICES`）。
- **AI Elements**（`src/kit/templates/conversation-page.tsx`）：改编自 [vercel/ai-elements](https://github.com/vercel/ai-elements)（commit `ca8be600bfd01b3131f9bf6134b51602a71f4374`），采用 **Apache-2.0** 许可，`Copyright 2023 Vercel, Inc.`，原件见 [src/kit/licenses/ai-elements.LICENSE](src/kit/licenses/ai-elements.LICENSE)（并收录于仓库根 `THIRD-PARTY-NOTICES`）。
- 其他依赖封装记录与留存许可原件见 [src/kit/SOURCES.md](src/kit/SOURCES.md) 与 `src/kit/licenses/`。

## JetBrains Mono 验证码字体

`crates/module-account/assets/fonts/JetBrainsMono-Bold.ttf` 来自
[JetBrains/JetBrainsMono](https://github.com/JetBrains/JetBrainsMono)，用于生成账号验证码。
字体与同目录的 [OFL.txt](crates/module-account/assets/fonts/OFL.txt) 均按原始字节保留。
字体采用 **SIL Open Font License 1.1（OFL-1.1）**，不随本项目（见仓库根目录 `LICENSE`）重新许可。
分发字体或包含字体的应用时，须随附原版权声明和 OFL 许可全文；修改或再分发字体须遵守
OFL 的保留字体名称、不得单独售卖及衍生字体继续采用 OFL 等要求，具体以原许可为准。

## vendor/calamine

`vendor/calamine` 来自 calamine **0.37.0** 的 crates.io 发布包，采用 **MIT** 许可。
上游：[tafia/calamine](https://github.com/tafia/calamine)，发布包记录 commit
`f2c5948242fdfe390e292313a1f87f9db19b9633`，发布包 SHA-256 为
`c9ca341b94bc4b29e08970b1a03914fad2dfe177e2ecb67fcd6de9046004aafb`。

源码补丁移除了按不可信共享字符串 `uniqueCount` 预分配内存的提示；独立 manifest
去除示例、基准及开发依赖，并禁止发布、独立于 workspace。补丁、来源和逐字节对照办法见
[PATCHES.md](vendor/calamine/PATCHES.md)。2026-11-20 从 0.36.1 升级到 0.37.0（改用 zip 9），源码补丁原样重新应用。
原始 [LICENSE-MIT.md](vendor/calamine/LICENSE-MIT.md) 逐字节保留，正文如下：

The MIT License (MIT)

Copyright (c) 2016 Johann Tuffe

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:


The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.


THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.  IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

## tauri-plugin-window-state

vendor/tauri-plugin-window-state is adapted from tauri-plugin-window-state 2.5.0, from the [Tauri plugins workspace](https://github.com/tauri-apps/plugins-workspace/tree/a2364a5f216324439feedeb25b2db74e7b1eba90/plugins/window-state).

This project elects the MIT license from the upstream MIT OR Apache-2.0 offer. Copyright notices, SPDX identifiers, and both license texts are retained in LICENSE_MIT and LICENSE_APACHE-2.0. The upstream crate SHA-256 is 5d6815cab7b212f9cfe16a9d79d8d22f9e14159e4a9460f7dec1467167a008e3.

This is a substantial adaptation: explicit state-file paths, strict main-window geometry storage, corruption protection, monitor/DPI handling, atomic writes, and explicit shutdown flushing. Sources, comparison records, and all changes are documented in vendor/tauri-plugin-window-state/PATCHES.md. No guest commands or JavaScript permissions are enabled.

## vendor/tauri-plugin-updater

`vendor/tauri-plugin-updater` 来自 Tauri plugins-workspace，保留既有安全补丁。
选择 MIT，保留上游 `LICENSE_MIT`、`LICENSE_APACHE-2.0`、`LICENSE.spdx` 与版权正文；来源提交、发布包 SHA-256、补丁和验证边界见其 `PATCHES.md`。

### Rust 标准库改编片段（rust-lang/rust）— LICENSE-MIT

`escape_nsis_current_exe_arg` 的源码注释记录了对 [`rust-lang/rust` commit
`1c047506f94cd2d05228eb992b0a6bbed1942349` 的 `library/std/src/sys/args/windows.rs`（第 174 行 `append_arg`）](https://github.com/rust-lang/rust/blob/1c047506f94cd2d05228eb992b0a6bbed1942349/library/std/src/sys/args/windows.rs#L174) 的改编。
该文件无逐文件许可头；该 commit 的仓库根 [`COPYRIGHT`](https://github.com/rust-lang/rust/blob/1c047506f94cd2d05228eb992b0a6bbed1942349/COPYRIGHT)
写明 `Apache-2.0 OR MIT` 双重许可，版权归 The Rust Project Contributors。本项目选择 **MIT**。
核对于 2026-10-20；下附该 commit 的 [`LICENSE-MIT`](https://github.com/rust-lang/rust/blob/1c047506f94cd2d05228eb992b0a6bbed1942349/LICENSE-MIT) 全文。

```text
Copyright (c) The Rust Project Contributors

Permission is hereby granted, free of charge, to any
person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the
Software without restriction, including without
limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software
is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice
shall be included in all copies or substantial portions
of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF
ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED
TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT
SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR
IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
```

## 发布包缺少完整许可正文的依赖

以下正文补充发布包中缺失的许可条款，与生成的第三方许可清单一同分发。

### react-remove-scroll-bar 2.3.8 — LICENSE（theKashey/react-remove-scroll-bar）

许可：MIT。来源仓库：[theKashey/react-remove-scroll-bar](https://github.com/theKashey/react-remove-scroll-bar)。

```text
MIT License

Copyright (c) 2025 Anton Korzunov <thekashey@gmail.com>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### alloc-stdlib 0.3.0 — LICENSE（dropbox/rust-alloc-no-stdlib）

许可：BSD-3-Clause。来源仓库：[dropbox/rust-alloc-no-stdlib](https://github.com/dropbox/rust-alloc-no-stdlib)。

```text
Copyright (c) 2016 Dropbox, Inc.
All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### ts-rs 12.0.1 — LICENSE（Aleph-Alpha/ts-rs）

许可：MIT。来源仓库：[Aleph-Alpha/ts-rs](https://github.com/Aleph-Alpha/ts-rs)。

```text
MIT License

Copyright (c) 2020 Aleph Alpha GmbH

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### webview2-com 0.39.1 / webview2-com-sys 0.39.1 — LICENSE（wravery/webview2-rs）

许可：MIT。来源仓库：[wravery/webview2-rs](https://github.com/wravery/webview2-rs)。

```text
MIT License

Copyright (c) 2021 Bill Avery

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### sqlx-core、sqlx-mysql、sqlx-postgres、sqlx-sqlite 0.9.0 — MIT

这四个子包的 LICENSE-MIT 指向上一级目录。它们与 [sqlx 0.9.0](https://crates.io/crates/sqlx/0.9.0) 的发布包记录同一提交 003b698e99e024f3621b8043a2426fde5b741171。本次分发采用 MIT，以下为该提交[仓库根 LICENSE-MIT](https://github.com/launchbadge/sqlx/blob/003b698e99e024f3621b8043a2426fde5b741171/LICENSE-MIT) 的全文。

```text
Copyright (C) SQLx Contributors
Portions of this work Copyright (C) LaunchBadge, LLC

Permission is hereby granted, free of charge, to any
person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the
Software without restriction, including without
limitation the rights to use, copy, modify, merge,
publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software
is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice
shall be included in all copies or substantial portions
of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF
ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED
TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A
PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT
SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR
IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.
```

### @streamdown/cjk 1.0.4、remend 1.4.0、streamdown 2.7.0 — Apache-2.0

三个发布包的 LICENSE 均含相同的版权声明和 Apache License 2.0 授权通知。下方保留原文，并附上通知指明的[完整条款](https://www.apache.org/licenses/LICENSE-2.0)，条款与本仓 vendor/tauri-plugin-updater/LICENSE_APACHE-2.0 一致。

```text
Copyright 2023 Vercel, Inc.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.

Apache License
                           Version 2.0, January 2004
                        http://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS
```
