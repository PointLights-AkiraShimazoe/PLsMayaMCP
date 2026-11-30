# サードパーティ表記 / Third-Party Notices

PLsMayaMCP 本体は [MIT License](LICENSE)（Copyright (c) 2026 Akira Shimazoe）で公開しています。
このファイルは、リポジトリに **同梱しているもの**、**取得して使うもの**、**参考にしたもの** のライセンスと権利表記をまとめたものです。

---

## 1. リポジトリに同梱しているもの

### Archify（図の表示用ランタイム）

`docs/diagrams/*.html` は [Archify](https://github.com/tt-a1i/archify) で生成した図です。各 HTML には Archify の表示用ランタイム（JavaScript / CSS）が埋め込まれています。

- 権利表記: Copyright (c) 2026 tt-a1i (Archify) / Copyright (c) 2025 Cocoon AI
- Archify 3.x で生成した図（`setup.html`、`setup-architecture.html`、`dedicated-launch.html`、`dedicated-launch-architecture.html`、`host-build.html`、`host-build-architecture.html`）: Apache License 2.0。NOTICE とライセンス全文は各 HTML 内にも埋め込まれています。
- ライセンス全文:
  - [licenses/Archify-LICENSE-Apache-2.0.txt](licenses/Archify-LICENSE-Apache-2.0.txt)
  - [licenses/Archify-NOTICE.txt](licenses/Archify-NOTICE.txt)
- 図の内容（ノード・説明文）は PLsMayaMCP の作者が書いたもので、本体と同じ MIT License です。

### JetBrains Mono（図の等幅フォント）

図には JetBrains Mono のサブセットが埋め込まれています。

- 権利表記: Copyright 2020 The JetBrains Mono Project Authors (https://github.com/JetBrains/JetBrainsMono)
- ライセンス: SIL Open Font License 1.1 — [licenses/JetBrainsMono-OFL-1.1.txt](licenses/JetBrainsMono-OFL-1.1.txt)

### 図の来歴メタデータ

`docs/images/*.svg` と `docs/setup-flow.svg` には、作成ツールが付けた C2PA 来歴メタデータ（「Claude（Anthropic）が作成・変更に関わった」旨の署名）が入っています。図の内容は本体と同じ MIT License です。

---

## 2. 同梱せず、インストール時に取得するもの

`setup.bat` → `uv sync` が PyPI から取得します。リポジトリには含みません。各ライセンスは取得先の表記に従います。

| パッケージ | 用途 | ライセンス |
|---|---|---|
| [mcp](https://pypi.org/project/mcp/)（Model Context Protocol Python SDK） | MCP サーバ | MIT |
| [httpx](https://pypi.org/project/httpx/) | HTTP クライアント | BSD-3-Clause |
| 上記の依存パッケージ（pydantic、anyio、starlette など） | — | 各パッケージの表記に従う |

[uv](https://github.com/astral-sh/uv)（Apache-2.0 / MIT）は、未導入の場合に `setup.bat` が公式手順で取得します。

---

## 3. Autodesk Maya について

- PLsMayaMCP は Autodesk 社の公式製品ではなく、Autodesk 社との提携・承認もありません。
- Autodesk Maya は含みません。利用者自身が正規ライセンスの Maya を用意してください。PLsMayaMCP は Maya の公開 API（`maya.cmds` など）を Maya の中から呼ぶだけです。
- Autodesk および Maya は、Autodesk, Inc. またはその子会社・関連会社の米国およびその他の国における登録商標または商標です。

---

## 4. 参考にしたプロジェクト（コードは含みません）

設計の参考にしました。コードはコピーしておらず、PLsMayaMCP は独自に実装しています（公開前にトークン列の類似検査を行い、一般的な定型句以外の一致が無いことを確認済み）。いずれも MIT License です。

| プロジェクト | 権利表記 |
|---|---|
| [GimbalGoats/GG_MayaMCP](https://github.com/GimbalGoats/GG_MayaMCP) | Copyright (c) 2025 Maya MCP Contributors |
| [chadrik/maya-mcp-server](https://pypi.org/project/maya-mcp-server/) | Copyright (c) 2026 Chad Dombrova |
| [PatrickPalmer/MayaMCP](https://github.com/PatrickPalmer/MayaMCP) | Copyright (c) 2025 Patrick Palmer |
| [loonghao/dcc-mcp-maya](https://pypi.org/project/dcc-mcp-maya/) | Copyright (c) 2024 Hal |
| [abrahamADSK/maya-mcp](https://glama.ai/mcp/servers/abrahamADSK/maya-mcp) | Copyright (c) 2026 maya-mcp contributors |
| [ahujasid/blender-mcp](https://github.com/ahujasid/blender-mcp) | Copyright (c) 2025 Siddharth Ahuja |

---

## 5. その他の名称

Claude は Anthropic, PBC の、Codex は OpenAI の、Blender は Blender Foundation の商標または名称です。PLsMayaMCP はこれらの各社・団体と提携しておらず、承認も受けていません。
